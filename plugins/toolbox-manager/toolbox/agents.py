"""Compare and explicitly apply the distributable global AGENTS.md template."""
from dataclasses import dataclass
import difflib
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

from .storage import ToolboxError, mutation_lock


def absolute_path(value):
    return Path(os.path.abspath(Path(value).expanduser()))


def codex_home():
    return absolute_path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def check_path(path):
    """Reject symbolic links, junctions and other reparse points in the whole path."""
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ToolboxError(f"Linked paths are not supported for AGENTS.md: {component}")
        if component != path and not stat.S_ISDIR(info.st_mode):
            raise ToolboxError(f"Expected a directory: {component}")


@dataclass
class FileState:
    path: Path | None
    state: str
    data: bytes | None = None
    error: str | None = None

    @property
    def digest(self):
        return sha256(self.data) if self.data is not None else None

    def metadata(self):
        return {
            "path": str(self.path) if self.path is not None else None,
            "state": self.state,
            "sha256": self.digest,
            "bytes": len(self.data) if self.data is not None else None,
            "error": self.error,
        }


def file_state(path):
    if path is None:
        return FileState(None, "unavailable", error="Select a reviewed Codex Toolbox checkout or snapshot with --repo.")
    try:
        check_path(path)
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ToolboxError(f"Expected a regular UTF-8 text file: {path}")
        data = path.read_bytes()
        check_path(path)
        data.decode("utf-8")
        return FileState(path, "present", data)
    except FileNotFoundError:
        return FileState(path, "missing")
    except UnicodeDecodeError:
        return FileState(path, "invalid", error=f"AGENTS.md must be valid UTF-8: {path}")
    except (OSError, ToolboxError) as exc:
        return FileState(path, "invalid", error=str(exc))


def read_merged_file(path):
    selected = file_state(absolute_path(path))
    if selected.state != "present":
        raise ToolboxError(selected.error or f"Merged content file is missing: {selected.path}")
    return selected.data


def preview_token(snapshot, mode, desired):
    """Bind the reviewed source, existing destination and exact proposed bytes."""
    return sha256(json.dumps([snapshot, mode, sha256(desired)], separators=(",", ":")).encode("utf-8"))


def unified_diff(current, desired, desired_label):
    lines = difflib.unified_diff(
        current.decode("utf-8").splitlines(keepends=True),
        desired.decode("utf-8").splitlines(keepends=True),
        fromfile="local/AGENTS.md",
        tofile=desired_label,
    )
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)


class AgentsManager:
    def __init__(self, repo=None):
        self.repo = absolute_path(repo) if repo else None
        self.template_path = self.repo / "docs/templates/AGENTS.md" if self.repo else None
        self.local_path = codex_home() / "AGENTS.md"
        self.private = self.local_path.parent / ".toolbox-agents"

    def _read(self):
        template, local = file_state(self.template_path), file_state(self.local_path)
        if self.repo and self.local_path.is_relative_to(self.repo):
            local = FileState(self.local_path, "invalid", error="CODEX_HOME must be outside the selected repository.")
        return template, local

    def _status(self, template, local):
        ready = template.state == "present" and local.state in {"present", "missing"}
        if not ready:
            state = "unavailable"
        elif local.state == "missing":
            state = "local_missing"
        else:
            state = "matches_template" if local.data == template.data else "different"
        return {
            "state": state,
            "ready_for_preview": ready,
            "template": template.metadata(),
            "local": local.metadata(),
            "development_rules_path": str(self.repo / "AGENTS.md") if self.repo else None,
            "backup_directory": str(self.private / "backups"),
        }

    def status(self):
        return self._status(*self._read())

    def _snapshot(self, template, local):
        return sha256(json.dumps(
            [str(template.path), template.digest, str(local.path), local.state, local.digest],
            ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8"))

    def preview(self, merged=None, *, include_text=False):
        template, local = self._read()
        result = self._status(template, local)
        if not result["ready_for_preview"]:
            return {**result, "preview_id": None, "diff": None}
        desired = template.data if merged is None else merged
        desired.decode("utf-8")  # validate before producing a usable preview token
        mode = "replace" if merged is None else "merge"
        snapshot = self._snapshot(template, local)
        result.update(
            snapshot_id=snapshot,
            preview_id=preview_token(snapshot, mode, desired),
            mode=mode,
            proposed_sha256=sha256(desired),
            proposed_bytes=len(desired),
            diff=unified_diff(local.data or b"", desired, "template/AGENTS.md" if merged is None else "merged/AGENTS.md"),
        )
        if include_text:
            result["template_text"] = template.data.decode("utf-8")
            result["local_text"] = local.data.decode("utf-8") if local.data is not None else None
        return result

    def _reviewed(self, token, merged):
        template, local = self._read()
        if not self._status(template, local)["ready_for_preview"]:
            raise ToolboxError(template.error or local.error or "Repository template is missing; select a reviewed source.")
        mode = "replace" if merged is None else "merge"
        desired = template.data if merged is None else merged
        desired.decode("utf-8")
        if token != preview_token(self._snapshot(template, local), mode, desired):
            raise ToolboxError("The preview no longer matches the source, local AGENTS.md or proposed content. Review a new diff.")
        return template, local, desired, mode

    def apply(self, token, merged=None):
        # Check the exact reviewed versions before creating any state or backup.
        template, local, desired, mode = self._reviewed(token, merged)
        if local.data == desired:
            return {**self._status(template, local), "changed": False, "backup": None, "mode": mode}
        check_path(self.private / "operation.lock")
        with mutation_lock(self.private):
            check_path(self.private / "operation.lock")
            template, local, desired, mode = self._reviewed(token, merged)
            backup = None
            if local.data is not None:
                backup_dir = self.private / "backups"
                check_path(backup_dir)
                backup_dir.mkdir(mode=0o700, exist_ok=True)
                check_path(backup_dir)
                # Publish a complete, unique private backup before staging a replacement.
                fd, name = tempfile.mkstemp(prefix=".backup-writing-", dir=backup_dir)
                partial = Path(name)
                backup = backup_dir / (partial.name.replace(".backup-writing-", "AGENTS-", 1) + ".md")
                try:
                    with os.fdopen(fd, "wb") as stream:
                        stream.write(local.data)
                        stream.flush()
                        os.fsync(stream.fileno())
                    check_path(backup)
                    os.rename(partial, backup)
                finally:
                    partial.unlink(missing_ok=True)
            check_path(self.local_path)
            fd, name = tempfile.mkstemp(prefix=".agents-writing-", dir=self.local_path.parent)
            stage = Path(name)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(desired)
                    stream.flush()
                    os.fsync(stream.fileno())
                if local.state == "present":
                    os.chmod(stage, stat.S_IMODE(self.local_path.lstat().st_mode))
                # Also detect edits made outside this manager while staging.
                self._reviewed(token, merged)
                check_path(self.local_path)
                try:
                    if local.state == "missing":
                        # Atomic creation with no overwrite of a concurrent new file.
                        if os.name == "nt":
                            os.rename(stage, self.local_path)
                        else:
                            os.link(stage, self.local_path)
                    else:
                        os.replace(stage, self.local_path)
                except OSError as exc:
                    raise ToolboxError(f"AGENTS.md write failed; backup: {backup}: {exc}") from exc
            finally:
                stage.unlink(missing_ok=True)
            template, after = self._read()
            if after.data != desired:
                raise ToolboxError(f"AGENTS.md readback did not match proposed bytes; backup: {backup}")
            return {**self._status(template, after), "changed": True, "backup": str(backup) if backup else None, "mode": mode}
