"""Stable JSON CLI for agents; no-argument launches the native desktop interface."""
from pathlib import Path
import argparse
import json
import sys

from .manager import Manager
from .storage import ToolboxError


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ToolboxError(message)


def default_repo():
    candidate = Path(__file__).resolve().parents[3]
    return candidate if (candidate / "catalog/catalog.json").is_file() else None


def parser():
    root = Parser(description="Personal Codex plugin and companion-service manager")
    root.add_argument("--repo", type=Path, default=default_repo(), help="Toolbox checkout or immutable source snapshot")
    root.add_argument("--home", type=Path, help="Installation/data root; defaults to TOOLBOX_HOME or user app data")
    root.add_argument("--json", action="store_true", help="Machine-readable result (also used on errors)")
    commands = root.add_subparsers(dest="command")
    listing = commands.add_parser("list", help="Discover catalog plugins")
    listing.add_argument("--query", default="")
    for name in ["doctor", "status", "validate", "gui", "lock-catalog"]:
        commands.add_parser(name)
    release = commands.add_parser("bundle")
    release.add_argument("--output", type=Path, required=True)
    for name in ["plan", "install", "update", "register", "verify", "rollback"]:
        command = commands.add_parser(name)
        command.add_argument("plugin")
        if name in {"install", "update"}:
            mode = command.add_mutually_exclusive_group()
            mode.add_argument("--register-codex", dest="register_codex", action="store_true", help="Install through Codex from the configured Git source (default)")
            mode.add_argument("--prepare-only", dest="register_codex", action="store_false", help="Prepare verified artifacts/services without installing in Codex")
            command.set_defaults(register_codex=True)
        if name == "rollback":
            command.add_argument("--register-codex", action="store_true", help="Unsupported: rejected before changing state")
    service = commands.add_parser("service")
    service.add_argument("action", choices=["start", "stop"])
    service.add_argument("service")
    refresh = commands.add_parser("refresh")
    refresh.add_argument("--ref", default="main")
    return root


def dispatch(args):
    manager = Manager(args.repo, args.home)
    command = args.command
    if command == "list":
        return manager.list(args.query)
    if command == "validate":
        return manager.catalog().verify()
    if command == "lock-catalog":
        from .release import lock_catalog
        if not manager.repo:
            raise ToolboxError("--repo is required")
        return lock_catalog(manager.repo)
    if command == "bundle":
        from .release import bundle
        if not manager.repo:
            raise ToolboxError("--repo is required")
        return bundle(manager.repo, args.output)
    if command in {"doctor", "status"}:
        return getattr(manager, command)()
    if command in {"plan", "register", "verify"}:
        return getattr(manager, command)(args.plugin)
    if command in {"install", "update"}:
        return manager.install(args.plugin, args.register_codex)
    if command == "rollback":
        return manager.rollback(args.plugin, args.register_codex)
    if command == "service":
        return manager.service(args.action, args.service)
    if command == "refresh":
        return manager.refresh(args.ref)
    raise ToolboxError("Unknown command")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = None
    try:
        args = parser().parse_args(argv)
        if args.command in {None, "gui"}:
            from .gui import launch
            launch(args.repo, args.home)
            return 0
        result = dispatch(args)
        pending = (result.get("registration", {}).get("status") == "pending"
                   or (args.command == "register" and result.get("status") == "pending"))
        failed_check = args.command == "verify" and (not result.get("services_healthy", False)
                                                      or not result.get("native_registered", False))
        failed_restart = bool(result.get("restart_failures"))
        code = 3 if pending or failed_check or failed_restart else 0
        print(json.dumps({"ok": code == 0, "result": result}, ensure_ascii=False, indent=2))
        return code
    except (ToolboxError, OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

