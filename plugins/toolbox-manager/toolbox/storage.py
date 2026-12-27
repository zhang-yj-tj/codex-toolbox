"""Bounded artifacts, atomic receipts and cross-process mutation locking."""
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
import hashlib
import errno
import json
import os
import re
import shutil
import stat
import tempfile
import time
import urllib.request
import zipfile


class ToolboxError(Exception):
    pass


def default_home():
    override = os.environ.get("TOOLBOX_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "CodexToolbox"
    return Path.home() / ".local/share/codex-toolbox"


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
        raise ToolboxError(f"Invalid component identifier: {value!r}")
    return value


def inside(root, relative):
    """Resolve a relative path, rejecting traversal and links outside root."""
    root = Path(root).resolve()
    if not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative:
        raise ToolboxError("Expected a portable relative path")
    part = PurePosixPath(relative)
    if part.is_absolute() or ".." in part.parts:
        raise ToolboxError("Path escapes its managed root")
    target = root.joinpath(*part.parts).resolve()
    if target == root:
        raise ToolboxError("Path escapes its managed root")
    if target.is_relative_to(root):
        return target
    # Windows app-container redirection can resolve a child to its physical
    # LocalCache path while leaving the root spelled as its redirected alias.
    # Compare directory identities instead of trusting either path spelling.
    for parent in target.parents:
        try:
            if os.path.samefile(root, parent):
                return target
        except OSError:
            continue
    raise ToolboxError("Path escapes its managed root")


def read_json(path, default=None):
    path = Path(path)
    if not path.exists() and default is not None:
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ToolboxError(f"Cannot read JSON: {path}") from exc


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".writing-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class MutationBusy(ToolboxError):
    """No mutation has started under this lock."""


@contextmanager
def mutation_lock(home, timeout=10):
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    path = home / "operation.lock"
    # Windows permits locking past EOF. Writing an initial byte before taking
    # the lock races with another process that has already locked that byte.
    with path.open("a+b", buffering=0) as stream:
        deadline = time.monotonic() + timeout
        while True:
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                if time.monotonic() >= deadline:
                    raise MutationBusy("Another Toolbox operation is running; retry after it finishes") from None
                time.sleep(0.1)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


IGNORED = {"__pycache__", ".git", ".pytest_cache"}


def tree_digest(root):
    root = Path(root).resolve()
    digest = hashlib.sha256()
    count = 0
    # pathlib ordering is case-insensitive on Windows; digest order must be identical everywhere.
    for item in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        relative = item.relative_to(root)
        if any(part in IGNORED for part in relative.parts):
            continue
        if item.is_symlink() or (hasattr(item, "is_junction") and item.is_junction()):
            raise ToolboxError("Artifact trees may not contain symbolic links or junctions")
        if item.is_file():
            count += 1
            digest.update(relative.as_posix().encode("utf-8") + b"\0")
            digest.update(hashlib.sha256(item.read_bytes()).digest())
    if not count:
        raise ToolboxError("Empty artifact")
    return digest.hexdigest()


def copy_tree(source, destination):
    tree_digest(source)  # reject links before shutil follows anything
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns(*IGNORED))


def safe_unzip(archive, target, max_bytes=256 * 1024 * 1024):
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        if len(members) > 10000 or sum(m.file_size for m in members) > max_bytes:
            raise ToolboxError("Archive exceeds extraction limits")
        seen = set()
        for member in members:
            name = member.filename.rstrip("/")
            if not name:
                continue
            if name != PurePosixPath(name).as_posix():
                raise ToolboxError("Non-canonical archive path")
            target_path = inside(target, name)
            key = name.casefold()
            if key in seen:
                raise ToolboxError("Duplicate archive path")
            seen.add(key)
            for part in PurePosixPath(name).parts:
                if part.endswith((".", " ")) or re.match(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", part, re.I):
                    raise ToolboxError("Unsafe Windows archive filename")
            mode = member.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ToolboxError("Archive symbolic links are not supported")
            if member.is_dir():
                target_path.mkdir(parents=True, exist_ok=True)
            else:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(member) as src, target_path.open("wb") as out:
                    shutil.copyfileobj(src, out)


def download(url, target, sha256, max_bytes=128 * 1024 * 1024):
    from urllib.parse import urlsplit
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ToolboxError("Artifact URLs must use HTTPS without embedded credentials")
    if not re.fullmatch(r"[0-9a-f]{64}", sha256 or ""):
        raise ToolboxError("An exact SHA-256 is required for downloaded artifacts")
    digest, size = hashlib.sha256(), 0
    with urllib.request.urlopen(url, timeout=30) as response, Path(target).open("wb") as output:
        if urlsplit(response.url).scheme != "https":
            raise ToolboxError("Insecure redirect rejected")
        while chunk := response.read(1024 * 1024):
            size += len(chunk)
            if size > max_bytes:
                raise ToolboxError("Download exceeds artifact size limit")
            digest.update(chunk)
            output.write(chunk)
    if digest.hexdigest() != sha256:
        raise ToolboxError("Artifact checksum mismatch; installation aborted")
