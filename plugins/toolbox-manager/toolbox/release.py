"""Maintainer commands: content locks and deterministic portable release archives."""
from pathlib import Path
import hashlib
import zipfile

from .storage import ToolboxError, atomic_json, inside, read_json, tree_digest


def lock_catalog(repo):
    repo = Path(repo).resolve()
    path = repo / "catalog/catalog.json"
    raw = read_json(path)
    for item in raw["plugins"]:
        item["sha256"] = tree_digest(inside(repo, item["path"]))
    for item in raw["services"]:
        if item["source"]["type"] == "bundled":
            item["sha256"] = tree_digest(inside(repo, item["source"]["path"]))
    atomic_json(path, raw)
    return {"locked": True, "catalog": str(path)}


def bundle(repo, output):
    from .catalog import Catalog
    repo, output = Path(repo).resolve(), Path(output).resolve()
    Catalog(repo).verify()
    output.mkdir(parents=True, exist_ok=True)
    version = read_json(repo / "plugins/toolbox-manager/plugin.json")["version"]
    name = f"codex-toolbox-{version}.zip"
    archive = output / name
    allowed = {".agents", ".github", "catalog", "docs", "plugins", "services", "schemas", "tests"}
    root_files = {"main.py", "README.md", "LICENSE", "SECURITY.md", "CONTRIBUTING.md", ".gitignore", ".gitattributes", "AGENTS.md"}
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for path in sorted(repo.rglob("*"), key=lambda p: p.relative_to(repo).as_posix()):
            relative = path.relative_to(repo)
            if any(part in {"__pycache__", ".git", ".pytest_cache"} for part in relative.parts):
                continue
            if relative.parts[0] not in allowed and relative.as_posix() not in root_files:
                continue
            if not path.is_file():
                continue
            if path.is_symlink():
                raise ToolboxError("Release inputs may not contain links")
            entry = zipfile.ZipInfo("codex-toolbox/" + relative.as_posix(), date_time=(2026, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            target.writestr(entry, path.read_bytes())
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / "SHA256SUMS").write_text(f"{digest}  {name}\n", encoding="utf-8")
    return {"archive": str(archive), "sha256": digest}
