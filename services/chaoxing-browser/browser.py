"""Launch only owned profiles; extract a pinned dependency without running installers."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parent


class Browser:
    def __init__(self, data_dir):
        self.data = Path(data_dir)
        self.children = {}

    def node(self):
        node = os.environ.get("CHAOXING_NODE") or shutil.which("node")
        if not node or not Path(node).is_file():
            raise ValueError("Node.js >=20 required; set CHAOXING_NODE to its absolute executable path")
        major = int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"], timeout=10, text=True).strip())
        if major < 20:
            raise ValueError("Node.js >=20 required")
        return node

    def browser_path(self):
        configured = os.environ.get("CHAOXING_BROWSER")
        paths = [configured] if configured else []
        for base in [os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")]:
            if base:
                paths += [str(Path(base) / suffix) for suffix in ["Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"]]
        paths += [shutil.which(n) for n in ["google-chrome", "chromium", "chromium-browser", "microsoft-edge"]]
        if os.name != "nt":
            paths += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
        for path in paths:
            if path and Path(path).is_file():
                return str(Path(path).resolve())
        raise ValueError("Chrome or Edge required; set CHAOXING_BROWSER to its absolute executable path")

    def package(self):
        metadata = json.loads((ROOT / "vendor/playwright.json").read_text())
        archive = ROOT / "vendor/playwright-core.tgz"
        if hashlib.sha256(archive.read_bytes()).hexdigest() != metadata["sha256"]:
            raise ValueError("Bundled Playwright digest mismatch")
        dest = self.data / "dependencies" / metadata["sha256"]
        marker = dest / ".complete"
        if not marker.exists():
            dest.mkdir(parents=True, exist_ok=True)
            with tarfile.open(archive, "r:gz") as tar:
                members = tar.getmembers()
                if len(members) > 1000 or sum(m.size for m in members) > 64 * 1024 * 1024:
                    raise ValueError("Dependency archive exceeds limits")
                for member in members:
                    parts = Path(member.name).parts
                    if not parts or parts[0] != "package" or member.issym() or member.islnk() or not (member.isdir() or member.isfile()):
                        raise ValueError("Unsafe dependency entry")
                    target = (dest / member.name).resolve()
                    if not target.is_relative_to(dest.resolve()):
                        raise ValueError("Dependency path escape")
                    if member.isfile():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(tar.extractfile(member).read())
                marker.write_text(metadata["version"])
        return dest / "package/index.js"

    def endpoint(self, role):
        receipt = self.data / "profiles" / role / "DevToolsActivePort"
        try:
            lines = receipt.read_text().splitlines()
            port = int(lines[0])
            if not 1 <= port <= 65535 or not lines[1].startswith("/devtools/browser/"):
                raise ValueError()
            url = f"http://127.0.0.1:{port}"
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + "/json/version", timeout=2) as response:
                version = json.load(response)
            if version["webSocketDebuggerUrl"] != f"ws://127.0.0.1:{port}{lines[1]}":
                raise ValueError()
            return url
        except (OSError, ValueError, KeyError, IndexError):
            raise ValueError("Role browser is not running; call login for this role") from None

    def login(self, role):
        # Validate the complete runtime before opening any window.
        self.node()
        self.package()
        try:
            self.endpoint(role)
            return {"opened": False, "role": role, "message": "Existing isolated role browser available"}
        except ValueError:
            pass
        profile = (self.data / "profiles" / role).resolve()
        profile.mkdir(parents=True, exist_ok=True)
        self.children[role] = subprocess.Popen([self.browser_path(), "--remote-debugging-port=0",
            "--remote-debugging-address=127.0.0.1", "--user-data-dir=" + str(profile),
            "--no-first-run", "--no-default-browser-check", "https://i.chaoxing.com/base?t=course"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(80):
            try:
                self.endpoint(role)
                return {"opened": True, "role": role, "message": "Log in manually in this isolated browser. CAPTCHA/2FA remain platform-controlled."}
            except ValueError:
                time.sleep(.1)
        raise ValueError("Isolated browser did not expose its loopback debugging endpoint")

    def call(self, role, operation, args):
        request = {"role": role, "operation": operation, "args": args, "endpoint": self.endpoint(role)}
        try:
            process = subprocess.run([self.node(), str(ROOT / "bridge.cjs"), str(self.package())],
                input=json.dumps(request), capture_output=True, encoding="utf-8", timeout=80)
        except subprocess.TimeoutExpired:
            raise ValueError("BROWSER_TIMEOUT: bridge timed out; inspect actual state before retrying, login expiry is not assumed") from None
        try:
            result = json.loads(process.stdout)
        except (ValueError, TypeError):
            raise ValueError("BRIDGE_PROTOCOL_ERROR: bridge returned no valid JSON; raw stderr was not exposed") from None
        if not isinstance(result, dict):
            raise ValueError("BRIDGE_PROTOCOL_ERROR: bridge returned an invalid response")
        if process.returncode or not result.get("ok"):
            messages = {
                "LOGIN_REQUIRED":"Role browser is on a login page; complete login there",
                "PAGE_NOT_READY":"Frames are still navigating; retry the read after the page settles",
                "PAGE_TIMEOUT":"Page/navigation timed out; login expiry is not assumed",
                "NAVIGATION_NOT_FOUND":"Native course navigation was not found; inspect the page or provide its read-page URL",
                "NAVIGATION_AMBIGUOUS":"Multiple native navigation targets match; inspect the page instead of guessing",
                "NAVIGATION_NOT_READY":"Requested list did not become readable; inspect the page, login expiry is not assumed",
                "UNSUPPORTED_VIEW":"Unsupported view for this role",
                "UNSUPPORTED_PAGE":"Browser operation failed on the current page; inspect its template and role browser"
            }
            code = result.get("code") if result.get("code") in messages else "UNSUPPORTED_PAGE"
            raise ValueError(code + ": " + messages[code])
        return result["result"]
