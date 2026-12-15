from pathlib import Path
import importlib.util
import json
import io
import os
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
        with tempfile.TemporaryDirectory() as directory,patch.object(module.sys,'argv',['main.py','publish','--repo',directory]),patch.object(publisher_bridge,'invoke',return_value={'published':True,'transport':'git-publisher'}) as invoke,patch.object(module,'publish',side_effect=AssertionError('old transport must not run')),patch.object(module.sys,'stdout',io.StringIO()):
            module.main()
        self.assertEqual(invoke.call_args.args[0],'publish_marketplace')
    def test_first_install_bootstrap_precedes_shared_login_and_never_uses_a_second_password(self):
        import sys
        sys.path.insert(0,str(ROOT/'plugins/plugin-importer'));import publisher_bridge
        order=[]
        def bootstrap(repo):order.append('bootstrap');return {'native_registered':True,'version':'0.2.0'}
        def setup(store):order.append('original-shared-login');return {'configured':True,'reused':True}
        def invoke(*args,**kwargs):order.append(args[0]);return {'reused':True}
        with patch.object(module.sys,'argv',['main.py','setup','--repo',str(ROOT)]),patch.object(publisher_bridge,'bootstrap',side_effect=bootstrap),patch.object(module,'setup',side_effect=setup),patch.object(publisher_bridge,'invoke',side_effect=invoke),patch.object(module.sys,'stdout',io.StringIO()):module.main()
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
        self.assertEqual(requests[0].full_url,module.SOURCE.split("/toolbox/")[0] + "/api/v1/users/zhang-yj/tokens")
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
        with patch.dict(os.environ,{"GIT_TRACE":"1","GIT_CURL_VERBOSE":"1","GIT_CONFIG_PARAMETERS":"unsafe","GCM_TRACE":"1"}):
            env = module.safe_environment("synthetic-not-real")
        for key in ["GIT_TRACE","GIT_CURL_VERBOSE","GIT_CONFIG_PARAMETERS","GCM_TRACE"]:
            self.assertNotIn(key,env)
        self.assertEqual(env["GIT_CONFIG_GLOBAL"],os.devnull)
        self.assertEqual(env["GIT_CONFIG_KEY_2"],"http." + module.SOURCE + ".extraHeader")
        self.assertNotIn("synthetic-not-real",json.dumps(env))

    def test_github_destination_rejected_before_credentials(self):
        with tempfile.TemporaryDirectory(prefix="importer-publish-") as directory:
            repo = Path(directory)
            (repo / "catalog").mkdir()
            (repo / "catalog/catalog.json").write_text(json.dumps({"marketplace":"codex-toolbox","marketplace_source":module.SOURCE}))
            calls = []
            def fake_git(path,*args,**kwargs):
                calls.append(args)
                if args == ("rev-parse","--show-toplevel"):
                    return str(repo)
                return "https://github.com/owner/market.git"
            with patch.object(module,"git",fake_git),patch.object(module.Store,"load",side_effect=AssertionError("credential must not be read")):
                with self.assertRaisesRegex(ValueError,"Gogs URL"):
                    module.publish(repo,module.Store(repo / "unused"))
            self.assertFalse(any(args[0] == "push" for args in calls))

    def test_publish_lost_response_reconciles_and_repeat_is_noop(self):
        with tempfile.TemporaryDirectory(prefix="importer-publish-") as directory:
            repo = Path(directory)
            (repo / "catalog").mkdir()
            (repo / "catalog/catalog.json").write_text(json.dumps({"marketplace":"codex-toolbox","marketplace_source":module.SOURCE}))
            remote = ["a"*40]
            pushes = []
            def fake_git(path,*args,**kwargs):
                if args == ("rev-parse","--show-toplevel"): return str(repo)
                if args[0] == "remote": return module.SOURCE
                if args[0] == "status": return ""
                if args[0] == "branch": return "main"
                if args == ("rev-parse","HEAD"): return "b"*40
                if args[0] == "ls-remote": return remote[0] + "\trefs/heads/main"
                if args[0] == "push":
                    self.assertEqual(args,("push",module.SOURCE,"HEAD:refs/heads/main"))
                    self.assertEqual(kwargs["password"],"synthetic-password")
                    pushes.append(args)
                    remote[0] = "b"*40
                    raise module.subprocess.TimeoutExpired("git",120)
                raise AssertionError(args)
            with patch.object(module,"git",fake_git),patch.object(module,"check_password",lambda value:None):
                result = module.publish(repo,MemoryStore("synthetic-password"))
                self.assertTrue(result["reconciled_after_transport_error"])
                self.assertFalse(module.publish(repo,MemoryStore())["changed"])
            self.assertEqual(len(pushes),1)
