"""Installed-controller verification shared by the five independent Adobe packages.

Keep the manager receipt and package checks aligned with interaction_launcher.py.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
import tomllib
from urllib.parse import urlsplit

MARKET = "codex-toolbox"
CONTROLLER = "windows-cowork"
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
MAX_JSON = 1024 * 1024

class ControllerError(ValueError):
    """A fixed safe diagnostic code; underlying exception details stay local."""


def _path(value):
    if not isinstance(value, (str, Path)) or not str(value) or len(str(value)) > 8192 or "\0" in str(value):
        raise ControllerError("INVALID_INTERACTION_PATH")
    source = Path(value).expanduser()
    if ".." in source.parts or str(source).startswith("\\\\"):
        raise ControllerError("INVALID_INTERACTION_PATH")
    path = Path(os.path.abspath(source))
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ControllerError("LINKED_INTERACTION_PATH")
    return path


def _file(path):
    path = _path(path)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ControllerError("UNVERIFIED_INTERACTION_FILE")
    return path


def _read(path, missing=None):
    path = _path(path)
    if not path.exists() and missing is not None:
        return missing
    with _file(path).open("rb") as stream:
        raw = stream.read(MAX_JSON + 1)
    if len(raw) > MAX_JSON:
        raise ControllerError("INTERACTION_RECORD_TOO_LARGE")
    return json.loads(raw.decode("utf-8-sig"))


def _local_home():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "CodexToolbox"


def _toolbox_home(value=None):
    return _path(value or os.environ.get("TOOLBOX_HOME") or _local_home())


def _codex_home():
    return _path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _tree_digest(root):
    digest = hashlib.sha256()
    count = 0
    for item in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        relative = item.relative_to(root)
        info = item.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ControllerError("LINKED_CONTROLLER_PACKAGE")
        if any(part in {"__pycache__", ".git", ".pytest_cache"} for part in relative.parts):
            continue
        if item.is_file():
            if info.st_nlink != 1:
                raise ControllerError("LINKED_CONTROLLER_PACKAGE")
            count += 1
            digest.update(relative.as_posix().encode("utf-8") + b"\0")
            digest.update(hashlib.sha256(item.read_bytes()).digest())
    if not count:
        raise ControllerError("EMPTY_CONTROLLER_PACKAGE")
    return digest.hexdigest()


def verify_controller(toolbox_home=None):
    """Require the manager's native receipt, enabled config and precise cache bytes."""
    try:
        saved = _read(_toolbox_home(toolbox_home) / "state.json", {}).get("plugins", {}).get(CONTROLLER)
        if not isinstance(saved, dict) or saved.get("native_registered") is not True:
            raise ControllerError("CONTROLLER_NOT_INSTALLED")
        version, expected = saved.get("version"), saved.get("source_sha256")
        if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise ControllerError("CONTROLLER_RECEIPT_INVALID")
        if not isinstance(expected, str) or not DIGEST.fullmatch(expected):
            raise ControllerError("CONTROLLER_RECEIPT_INVALID")
        source = saved.get("marketplace_source")
        if not isinstance(source, str) or any(c.isspace() for c in source):
            raise ControllerError("CONTROLLER_RECEIPT_INVALID")
        parsed = urlsplit(source)
        _ = parsed.port
        if (parsed.scheme not in {"http", "https", "ssh"} or not parsed.hostname
                or not parsed.path.strip("/") or parsed.password is not None or parsed.query or parsed.fragment
                or (parsed.username and parsed.scheme != "ssh") or saved.get("native_marketplace", MARKET) != MARKET):
            raise ControllerError("CONTROLLER_RECEIPT_INVALID")

        codex = _codex_home()
        config = tomllib.loads(_file(codex / "config.toml").read_text(encoding="utf-8-sig"))
        if config.get("plugins", {}).get(CONTROLLER + "@" + MARKET, {}).get("enabled") is not True:
            raise ControllerError("CONTROLLER_DISABLED")
        cache = _path(codex / "plugins/cache" / MARKET / CONTROLLER / version)
        installed = saved.get("native_installed_path")
        if not isinstance(installed, str) or not Path(installed).is_absolute() or _path(installed) != cache or not cache.is_dir():
            raise ControllerError("CONTROLLER_CACHE_NOT_VERIFIED")
        if _tree_digest(cache) != expected:
            raise ControllerError("CONTROLLER_CONTENT_CHANGED")
        manifest = _read(cache / "plugin.json")
        registration = _read(cache / "mcp.json").get("mcpServers", {}).get(CONTROLLER, {})
        if (manifest.get("name") != CONTROLLER or manifest.get("version") != version
                or registration.get("type") != "stdio" or registration.get("command") != "python"
                or registration.get("args") != ["-B", "${PLUGIN_ROOT}/main.py", "--stdio"]
                or registration.get("cwd") != "${PLUGIN_ROOT}"):
            raise ControllerError("CONTROLLER_ENTRY_UNSUPPORTED")
        for entry in ("main.py", "cowork/engine.py", "cowork/tk_host.py"):
            _file(cache / entry)
        return cache
    except ControllerError:
        raise
    except (OSError, ValueError, TypeError, AttributeError):
        raise ControllerError("CONTROLLER_RECEIPT_UNAVAILABLE") from None


def _engine(cache):
    if any(name == "cowork" or name.startswith("cowork.") for name in sys.modules):
        raise ControllerError("CONTROLLER_MODULE_ALREADY_LOADED")
    spec = importlib.util.spec_from_file_location("_verified_cowork_entry", cache / "main.py")
    if spec is None or spec.loader is None:
        raise ControllerError("CONTROLLER_ENTRY_UNSUPPORTED")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(cache))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module.Engine


_engine_class = None


def installed_engine():
    global _engine_class
    cache = verify_controller()
    if _engine_class is None:
        _engine_class = _engine(cache)
    if Path(sys.modules["cowork.engine"].__file__).resolve() != cache / "cowork/engine.py":
        raise ControllerError("CONTROLLER_RESTART_REQUIRED")
    return _engine_class()
