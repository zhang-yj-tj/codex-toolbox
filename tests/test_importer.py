from pathlib import Path
import importlib.util
import json
import io
import os
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("importer_entry",ROOT / "plugins/plugin-importer/main.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class MemoryStore:
    def __init__(self,password=None):
        self.password = password
        self.saved = 0

    def load(self):
        return self.password

    def save(self,value):
        self.password = value
        self.saved += 1


class ImporterTests(unittest.TestCase):
    def test_cli_publication_delegates_to_git_publisher_without_old_transport(self):
        sys_path=str(ROOT/'plugins/plugin-importer')
        import sys
        sys.path.insert(0,sys_path)
        import publisher_bridge
        with tempfile.TemporaryDirectory() as directory,patch.object(module.sys,'argv',['main.py','publish','--repo',directory]),patch.object(module,'default_store',return_value=Path(directory)/'synthetic.dpapi'),patch.object(publisher_bridge,'invoke',return_value={'published':True,'transport':'git-publisher'}) as invoke,patch.object(module,'git',side_effect=AssertionError('old Git transport must not run')),patch.object(module.sys,'stdout',io.StringIO()):
            module.main()
        self.assertEqual(invoke.call_args.args[0],'publish_marketplace')
    def test_first_install_bootstrap_precedes_shared_login_and_never_uses_a_second_password(self):
        import sys
        sys.path.insert(0,str(ROOT/'plugins/plugin-importer'));import publisher_bridge
        order=[]
        def bootstrap(repo):order.append('bootstrap');return {'native_registered':True,'version':'0.2.0'}
        def setup(store):order.append('original-shared-login');return {'configured':True,'reused':True}
        def invoke(*args,**kwargs):order.append(args[0]);return {'reused':True}
        with tempfile.TemporaryDirectory() as directory,patch.object(module,'default_store',return_value=Path(directory)/'synthetic.dpapi'),patch.object(module.sys,'argv',['main.py','setup','--repo',str(ROOT)]),patch.object(publisher_bridge,'bootstrap',side_effect=bootstrap),patch.object(module,'setup',side_effect=setup),patch.object(publisher_bridge,'invoke',side_effect=invoke),patch.object(module.sys,'stdout',io.StringIO()):module.main()
        self.assertEqual(order,['bootstrap','original-shared-login','reuse_importer_login'])
    def test_basic_auth_probe_uses_supported_endpoint_without_reading_tokens(self):
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self,*unused): pass
            def read(self,*unused): raise AssertionError("Token-list body must never be read")
        requests = []
        class Opener:
            def open(self,request,timeout):
                requests.append(request)
                return Response()
        with patch.object(module.urllib.request,"build_opener",return_value=Opener()):
            module.check_password("synthetic-only")
        self.assertEqual(requests[0].full_url,module.API)
        self.assertEqual(requests[0].get_method(),"GET")
        self.assertTrue(requests[0].get_header("Authorization").startswith("Basic "))

    def test_probe_only_bad_credentials_trigger_authentication_failed(self):
        for status in (401,403,404,405,500):
            failure = module.urllib.error.HTTPError(module.API,status,"synthetic",{},None)
            class Opener:
                def open(self,*args,**kwargs): raise failure
            with self.subTest(status=status), patch.object(module.urllib.request,"build_opener",return_value=Opener()):
                expected = module.AuthenticationFailed if status == 401 else ValueError
                with self.assertRaises(expected) as caught:
                    module.check_password("synthetic-only")
                if status != 401:
                    self.assertNotIsInstance(caught.exception,module.AuthenticationFailed)

    def test_all_actions_resolve_same_shared_store_across_install_paths(self):
        path = Path("synthetic-shared") / "plugin-importer-gogs.dpapi"
        with patch.object(module,"default_store",return_value=path):
            first = module.credential_store(SimpleNamespace(credential_file=None))
            second = module.credential_store(SimpleNamespace(credential_file=None))
        self.assertEqual(first.path,second.path)
        self.assertEqual(first.path,path)
        explicit = module.credential_store(SimpleNamespace(credential_file=Path("isolated-test.dpapi")))
        self.assertEqual(explicit.path,Path("isolated-test.dpapi"))

    def test_cli_errors_never_pause_or_replace_error_with_eof(self):
        with patch.object(module.sys,"argv",["main.py","publish"]), \
                patch.object(module.sys.stdin,"isatty",return_value=True), patch("builtins.input") as prompt:
            module.pause_for_desktop()
            prompt.assert_not_called()
        with patch.object(module.sys,"argv",["main.py"]), \
                patch.object(module.sys.stdin,"isatty",return_value=True), patch("builtins.input",side_effect=EOFError):
            module.pause_for_desktop()

    def test_git_trust_is_scoped_to_exact_checkout_and_does_not_write_global_config(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(module.shutil,"which",return_value="git"), \
                patch.object(module.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout="ok")) as run:
            module.git(Path(directory),"status","--porcelain")
            command = run.call_args.args[0]
            self.assertIn("safe.directory=" + Path(directory).resolve().as_posix(),command)
            self.assertNotIn("safe.directory=*",command)
            self.assertNotIn("--global",command)

    def test_first_setup_prompts_once_and_following_setup_reuses(self):
        store = MemoryStore()
        calls = []
        def prompt():
            calls.append("prompt")
            return "synthetic-test-only-password"
        def verify(value):
            self.assertEqual(value,"synthetic-test-only-password")
        self.assertFalse(module.setup(store,prompt,verify)["reused"])
        self.assertTrue(module.setup(store,prompt,verify)["reused"])
        self.assertEqual(calls,["prompt"])
        self.assertEqual(store.saved,1)

    def test_cancel_auth_failure_and_network_failure_preserve_existing_password(self):
        store = MemoryStore("previous-synthetic-secret")
        def bad_network(value):
            raise ValueError("network unavailable")
        def must_not_prompt():
            self.fail("Network errors must not trigger password replacement")
        with self.assertRaises(ValueError):
            module.setup(store,must_not_prompt,bad_network)
        def rejected(value):
            raise module.AuthenticationFailed("rejected")
        for prompt in [lambda:"new-synthetic-secret",lambda:(_ for _ in ()).throw(ValueError("cancelled"))]:
            with self.assertRaises(ValueError):
                module.setup(store,prompt,rejected)
        self.assertEqual(store.password,"previous-synthetic-secret")
        self.assertEqual(store.saved,0)

    @unittest.skipUnless(os.name == "nt","Current-user DPAPI requires Windows")
    def test_real_dpapi_roundtrip_temporary_file_never_plaintext(self):
        secret = "synthetic-only-密碼-for-dpapi"
        with tempfile.TemporaryDirectory(prefix="importer-dpapi-") as directory:
            store = module.Store(Path(directory) / "credential.dpapi")
            self.assertIsNone(store.load())
            store.save(secret)
            self.assertNotIn(secret.encode(),store.path.read_bytes())
            self.assertEqual(store.load(),secret)
            store.save(secret + "-updated")
            self.assertEqual(store.load(),secret + "-updated")
            self.assertEqual(len(list(Path(directory).iterdir())),1)

    def test_git_environment_is_scoped_and_trace_free(self):
        original = dict(os.environ)
        synthetic = {**original,"GIT_TRACE":"1","GIT_CURL_VERBOSE":"1","GIT_CONFIG_PARAMETERS":"unsafe","GCM_TRACE":"1"}
        # patch.dict clears and restores the native Windows environment; empty
        # variables can disappear from child processes during that restore.
        with patch.object(module.os,"environ",synthetic):
            env = module.safe_environment("synthetic-not-real")
        self.assertEqual(dict(os.environ),original)
        for key in ["GIT_TRACE","GIT_CURL_VERBOSE","GIT_CONFIG_PARAMETERS","GCM_TRACE"]:
            self.assertNotIn(key,env)
        self.assertEqual(env["GIT_CONFIG_GLOBAL"],os.devnull)
        self.assertEqual(env["GIT_CONFIG_KEY_2"],"http." + module.SOURCE + ".extraHeader")
        self.assertNotIn("synthetic-not-real",json.dumps(env))

    @unittest.skipUnless(os.name == "nt" and shutil.which("git"), "Windows and Git required")
    def test_git_environment_test_preserves_empty_native_values(self):
        environment = {k:v for k,v in os.environ.items() if not k.upper().startswith(("GIT_","GCM_"))}
        environment.update(GIT_CONFIG_COUNT="1",GIT_CONFIG_KEY_0="credential.helper",GIT_CONFIG_VALUE_0="")
        code = """
import io, os, subprocess, sys, unittest
sys.path.insert(0, 'tests')
from _fixture_env import fixture_env
from test_importer import ImporterTests
before = dict(os.environ)
with fixture_env({'CODEX_HOME': 'fixture'}):
    subprocess.run([sys.executable, '-c', "import os; assert os.environ['CODEX_HOME']=='fixture'"], check=True)
assert dict(os.environ) == before
r = unittest.TextTestRunner(stream=io.StringIO()).run(
    unittest.TestSuite([ImporterTests('test_git_environment_is_scoped_and_trace_free')]))
g = subprocess.run(['git', 'config', '--list'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
sys.exit(0 if r.wasSuccessful() and g.returncode == 0 else 1)
"""
        result=subprocess.run([sys.executable,'-c',code],cwd=ROOT,env=environment,stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.assertEqual(result.returncode,0,'Empty inherited Git config must remain usable after the importer test')

    def test_publish_routes_default_and_explicit_scope_only_through_verified_git_plugin(self):
        import sys
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            repo=Path(directory)
            with patch.dict(sys.modules,{'publisher_bridge':SimpleNamespace(invoke=lambda *args,**kwargs: (args,kwargs))}):
                args,kwargs=module.publish(repo)
                self.assertEqual(args,('publish_marketplace',{'repository_root':str(repo.resolve())}))
                self.assertEqual(kwargs,{'repo':repo})
                args,kwargs=module.publish(repo,['github'])
                self.assertEqual(args[1]['platforms'],['github'])
