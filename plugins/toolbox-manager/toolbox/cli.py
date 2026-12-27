"""Stable JSON CLI for agents; no-argument launches the native desktop interface."""
from pathlib import Path
import argparse
import json
import sys

from .manager import Manager
from .storage import ToolboxError, MutationBusy


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ToolboxError(message)


def default_repo():
    candidate = Path(__file__).resolve().parents[3]
    return candidate if (candidate / "catalog/catalog.json").is_file() else None


def parser(antigravity_available=None):
    if antigravity_available is None:
        from .antigravity import installed_bridge
        antigravity_available=installed_bridge(default_repo()) is not None
    root = Parser(description="Personal Codex plugin and companion-service manager")
    root.add_argument("--repo", type=Path, default=default_repo(), help="Toolbox checkout or immutable source snapshot")
    root.add_argument("--home", type=Path, help="Installation/data root; defaults to TOOLBOX_HOME or user app data")
    root.add_argument("--json", action="store_true", help="Machine-readable result (also used on errors)")
    root.set_defaults(platform="codex",resource_repo=None,bridge_home=None,antigravity_available=antigravity_available)
    if antigravity_available:
        root.add_argument("--platform", choices=["codex", "antigravity"], default="codex", help="Keep Codex and Antigravity catalogs/installations separate")
        root.add_argument("--resource-repo", type=Path, help="Antigravity resource checkout or reviewed immutable snapshot")
        root.add_argument("--bridge-home", type=Path, help="Explicit Antigravity bridge state for isolated tests; default reuses existing login/configuration")
    commands = root.add_subparsers(dest="command")
    update_all = commands.add_parser("update-all", help="Update installed manageable plugins and global rules in one operation")
    update_all.add_argument("--request-id", help="Reuse this batch ID to reconcile or resume an interrupted update")
    login = commands.add_parser("login", help="Open a verified installed plugin's nonactivating local login window")
    login.add_argument("plugin", choices=["antigravity-bridge", "plugin-importer", "git-publisher", "owner-ops", "colab-compute"])
    login.add_argument("--request-id", help="Stable interaction request; inspect before retrying an unknown result")
    login.add_argument("--device", help="Operations only: exact device ID from the private inventory")
    agents = commands.add_parser("agents", help="Compare and explicitly manage the global AGENTS.md")
    agents_actions = agents.add_subparsers(dest="agents_action", required=True)
    agents_actions.add_parser("status", help="Read source and local file state")
    diff = agents_actions.add_parser("diff", help="Preview exact changes without writing any files")
    diff.add_argument("--merged", type=Path, help="Reviewed merged content file (default previews the repository template)")
    apply = agents_actions.add_parser("apply", help="Apply an explicitly reviewed version after checking the preview ID")
    apply.add_argument("--preview-id", required=True)
    content = apply.add_mutually_exclusive_group(required=True)
    content.add_argument("--replace", action="store_true", help="Explicitly replace the local file with the repository template")
    content.add_argument("--merged", type=Path, help="Apply the merged content file from the preview")
    listing = commands.add_parser("list", help="Discover catalog plugins")
    listing.add_argument("--query", default="")
    if antigravity_available:
        commands.add_parser("installed", help="Read actual native Antigravity installations, not prepared artifacts")
        repository=commands.add_parser("repository", help="Show/select the Antigravity resource repository")
        repository.add_argument("action", choices=["show","set"], nargs="?", default="show")
        repository.add_argument("path", type=Path, nargs="?")
        repository.add_argument("--source", help="Explicit Git source URL without credentials")
        operation=commands.add_parser("operation-status", help="Read back an Antigravity mutation without replaying it")
        operation.add_argument("request_id")
    for name in ["doctor", "status", "validate", "gui", "lock-catalog"]:
        commands.add_parser(name)
    release = commands.add_parser("bundle")
    release.add_argument("--output", type=Path, required=True)
    for name in ["plan", "install", "update", "register", "verify", "rollback"]+(["uninstall", "enable", "disable"] if antigravity_available else []):
        command = commands.add_parser(name)
        command.add_argument("plugin")
        if antigravity_available and name in {"install", "update", "uninstall", "enable", "disable"}:
            command.add_argument("--request-id", help="Stable Antigravity operation ID; reused for uncertain outcomes")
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
    if args.command == "update-all":
        if args.platform != "codex":
            raise ToolboxError("update-all covers all three sections; use per-plugin commands for a platform-limited update")
        from .update_all import UpdateAll
        return UpdateAll(args.repo, args.home, args.resource_repo, args.bridge_home).run(args.request_id)
    if args.command == "agents":
        from .agents import AgentsManager, read_merged_file
        manager = AgentsManager(args.repo)
        if args.agents_action == "status":
            return manager.status()
        merged = read_merged_file(args.merged) if args.merged else None
        if args.agents_action == "diff":
            return manager.preview(merged)
        return manager.apply(args.preview_id, merged)
    if args.platform == "antigravity":
        from .antigravity import AntigravityManager
        manager=AntigravityManager(args.repo,args.home,args.resource_repo,args.bridge_home)
        command=args.command
        if command=="list":return manager.list(args.query)
        if command=="installed":return manager.installed()
        if command=="status":return {"repository":manager.repositories(),"inventory":manager.installed()}
        if command=="doctor":return manager.doctor()
        if command=="validate":return manager.catalog().verify()
        if command=="repository":
            if args.action=="show":return manager.repositories()
            if not args.path:raise ToolboxError("repository set requires PATH")
            return manager.set_repository(args.path,args.source)
        if command=="refresh":return manager.refresh(args.ref)
        if command=="plan":return manager.plan(args.plugin)
        if command=="verify":return manager.verify(args.plugin)
        if command=="operation-status":return manager.operation(args.request_id)
        if command in {"install","update","uninstall","enable","disable"}:
            return manager.change(command,args.plugin,args.request_id,prepare_only=not getattr(args,'register_codex',True))
        raise ToolboxError("This command is Codex-specific and is not supported for Antigravity")
    manager = Manager(args.repo, args.home)
    command = args.command
    if command == "login":
        return manager.login(args.plugin, args.request_id, args.device)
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
        result=getattr(manager, command)()
        if command=="doctor" and args.antigravity_available:
            result['optional_features']={'antigravity':{'available':True,'requires':'installed and enabled antigravity-bridge; no native CLI probe was performed'}}
        return result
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
        # Honor explicitly selected homes while detecting the optional plugin;
        # help alone must not probe the native CLI or create state directories.
        probe=argparse.ArgumentParser(add_help=False)
        probe.add_argument('--repo',type=Path,default=default_repo());probe.add_argument('--home',type=Path)
        for option in ('--platform', '--resource-repo', '--bridge-home'):
            probe.add_argument(option)
        probe.add_argument('--json', action='store_true')
        probe.add_argument('command', nargs='?')
        selected,_=probe.parse_known_args(argv)
        from .antigravity import installed_bridge
        # The batch owns its single verified optional-feature discovery. Do not
        # hash the bridge once to parse and again immediately inside the batch.
        optional = True if selected.command == 'update-all' else installed_bridge(selected.repo,selected.home) is not None
        args = parser(optional).parse_args(argv)
        if args.command in {None, "gui"}:
            from .gui import launch
            launch(args.repo, args.home, args.platform, args.resource_repo, args.bridge_home)
            return 0
        result = dispatch(args)
        pending = (result.get("registration", {}).get("status") == "pending"
                   or (args.command == "register" and result.get("status") == "pending"))
        failed_check = args.command == "verify" and (not result.get("services_healthy", False)
                                                      or not result.get("native_registered", False))
        capture_readiness = result.get("capture_readiness") or result.get("registration", {}).get("capture_readiness")
        if args.command == "verify" and capture_readiness:
            failed_check = not result.get("services_healthy", False) or not capture_readiness["native_install_verified"]
        capture_incomplete = capture_readiness is not None and capture_readiness["ready"] is not True
        browser_onboarding = result.get("browser_onboarding") or result.get("registration", {}).get("browser_onboarding")
        if args.command == "verify" and browser_onboarding:
            failed_check = not result.get("services_healthy", False) or not browser_onboarding["native_install_verified"]
        browser_incomplete = browser_onboarding is not None and browser_onboarding["ready"] is not True
        failed_restart = bool(result.get("restart_failures"))
        unavailable=args.command!="agents" and args.platform=="antigravity" and (result.get('available') is False or result.get('state') in {'unknown','executing','failed','command_succeeded_readback_required'})
        agents_unavailable = args.command == "agents" and args.agents_action == "diff" and not result["ready_for_preview"]
        batch_incomplete = args.command == "update-all" and result.get("state") != "completed"
        code = 3 if pending or failed_check or failed_restart or unavailable or capture_incomplete or browser_incomplete or agents_unavailable or batch_incomplete else 0
        print(json.dumps({"ok": code == 0, "result": result}, ensure_ascii=False, indent=2))
        return code
    except MutationBusy as exc:
        print(json.dumps({"ok": False, "state": "waiting", "retry_after_ms": 1000,
                          "error": str(exc), "resource": "mutation_lock", "readback_required": True}))
        return 3
    except (ToolboxError, OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

