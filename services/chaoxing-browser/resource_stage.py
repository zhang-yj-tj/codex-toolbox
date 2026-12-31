"""Private, no-overwrite delivery of a bounded resource.

The caller must supply a trusted, already validated directory and revalidate
the page/account immediately before delivery. No URL or credentials enter here.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import time


DOWNLOAD_LIMIT = 512 * 1024 * 1024


def download_arguments(role, arguments):
    if (role != "student" or not isinstance(arguments, dict)
            or set(arguments) != {"page_id", "resource_id", "request_id"}
            or not isinstance(arguments["page_id"], str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{8,128}", arguments["page_id"])
            or not isinstance(arguments["resource_id"], str)
            or not re.fullmatch(r"[a-f0-9]{64}", arguments["resource_id"])
            or not isinstance(arguments["request_id"], str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{8,128}", arguments["request_id"])):
        raise ValueError("RESOURCE_DOWNLOAD_ARGUMENTS: use the student page_id and resource_id from inspect_page")


def download_status_arguments(role, arguments):
    if (role != "student" or not isinstance(arguments, dict) or set(arguments) != {"request_id"}
            or not isinstance(arguments["request_id"], str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{8,128}", arguments["request_id"])):
        raise ValueError("RESOURCE_DOWNLOAD_ARGUMENTS: use the original student request_id")


def operation_id(generation, request_id):
    return hashlib.sha256((str(generation) + "\0" + request_id).encode("utf-8")).hexdigest()[:32]


def read_receipt(directory, ident):
    path = directory / (".cx-receipt-" + ident + ".json")
    try:
        state = path.lstat()
        if not stat.S_ISREG(state.st_mode) or state.st_nlink != 1 or state.st_size > 16384:
            raise ValueError("RESOURCE_OUTPUT_ERROR: invalid receipt")
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise ValueError("RESOURCE_OUTPUT_ERROR: invalid receipt") from None


def write_receipt(directory, ident, value, *, create=False):
    target = directory / (".cx-receipt-" + ident + ".json")
    payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if create:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload); stream.flush(); os.fsync(stream.fileno())
        return
    fd, temporary = tempfile.mkstemp(prefix=".cx-receipt-update-", suffix=".part", dir=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        try: os.unlink(temporary)
        except FileNotFoundError: pass


def recover_delivery(directory, ident, receipt):
    extension = receipt.get("extension")
    if (not isinstance(extension, str) or not re.fullmatch(r"[a-z0-9]{1,5}", extension)
            or receipt.get("operation_id") != ident or type(receipt.get("bytes")) is not int
            or not 0 <= receipt["bytes"] <= DOWNLOAD_LIMIT
            or not isinstance(receipt.get("sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", receipt["sha256"])):
        raise ValueError("RESOURCE_OUTPUT_ERROR: invalid recovery receipt")
    path = directory / (ident + "." + extension)
    try:
        before = path.lstat()
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size != receipt["bytes"]
                or getattr(before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            return None
        digest = hashlib.sha256()
        with path.open("rb") as source:
            if not os.path.samestat(before, os.fstat(source.fileno())):
                return None
            while chunk := source.read(1024 * 1024): digest.update(chunk)
            after = os.fstat(source.fileno())
        if not os.path.samestat(before, after) or before.st_size != after.st_size or digest.hexdigest() != receipt["sha256"]:
            return None
        return {"path":str(path), "bytes":before.st_size, "sha256":digest.hexdigest()}
    except FileNotFoundError:
        return None


def download_directory(data):
    directory = Path(data).resolve() / "downloads"
    directory.mkdir(mode=0o700, exist_ok=True)
    state = directory.lstat()
    if (not stat.S_ISDIR(state.st_mode)
            or getattr(state, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or directory.resolve() != directory
            or (os.name != "nt" and (state.st_uid != os.getuid() or state.st_mode & 0o077))):
        raise ValueError("RESOURCE_OUTPUT_ERROR: the service download directory must be private and local")
    return directory


class ResourceStage:
    def __init__(self, directory, limit, deadline, *, external=False, ident=None):
        if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
            raise ValueError("Invalid resource size limit")
        self.directory = Path(directory)
        self.limit = limit
        self.deadline = deadline
        self.path = None
        self.stream = None
        self.size = 0
        self.digest = hashlib.sha256()
        if ident is not None and (not external or not re.fullmatch(r"[a-f0-9]{32}", ident)):
            raise ValueError("Invalid resource operation identifier")
        self.operation_id = (ident or secrets.token_hex(16)) if external else None

    def __enter__(self):
        if self.operation_id:
            name = self.directory / f".cx-resource-{self.operation_id}.part"
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        else:
            fd, name = tempfile.mkstemp(prefix=".cx-resource-", suffix=".part", dir=self.directory)
        self.path = Path(name)
        self.stream = os.fdopen(fd, "wb")
        return self

    def write(self, chunk):
        if time.monotonic() >= self.deadline:
            raise TimeoutError("Resource download timed out")
        if not isinstance(chunk, bytes):
            raise TypeError("Expected bytes")
        if self.size + len(chunk) > self.limit:
            raise ValueError("RESOURCE_TOO_LARGE")
        self.stream.write(chunk)
        self.digest.update(chunk)
        self.size += len(chunk)

    def deliver(self, name, revalidate, *, streamed=None):
        # Restrict delivery to a single, portable name; never accept a path.
        if not isinstance(name, str) or not name or name in (".", "..") or any(c in name for c in '/\\:') or any(ord(c) < 32 for c in name) or name.endswith((' ', '.')):
            raise ValueError("Invalid destination name")
        if time.monotonic() >= self.deadline:
            raise TimeoutError("Resource download timed out")
        self.stream.flush()
        size, digest = self.size, self.digest.hexdigest()
        if self.operation_id:
            state = os.fstat(self.stream.fileno())
            if (not isinstance(streamed, dict) or streamed.get("operation_id") != self.operation_id
                    or type(streamed.get("bytes")) is not int or not 0 <= streamed["bytes"] <= self.limit
                    or streamed["bytes"] != state.st_size or not os.path.samestat(state, self.path.lstat())
                    or not stat.S_ISREG(state.st_mode) or state.st_nlink != 1
                    or not isinstance(streamed.get("sha256"), str)
                    or not re.fullmatch(r"[a-f0-9]{64}", streamed["sha256"])):
                raise ValueError("RESOURCE_OUTPUT_ERROR: invalid stream receipt")
            checked = hashlib.sha256()
            with self.path.open("rb") as source:
                if not os.path.samestat(state, os.fstat(source.fileno())):
                    raise ValueError("RESOURCE_OUTPUT_ERROR: staged file changed")
                while chunk := source.read(1024 * 1024):
                    if time.monotonic() >= self.deadline:
                        raise TimeoutError("Resource download timed out")
                    checked.update(chunk)
                after = os.fstat(source.fileno())
            if (not os.path.samestat(state, after) or state.st_size != after.st_size
                    or checked.hexdigest() != streamed["sha256"]):
                raise ValueError("RESOURCE_OUTPUT_ERROR: staged digest mismatch")
            size, digest = streamed["bytes"], streamed["sha256"]
        os.fsync(self.stream.fileno())
        self.stream.close()
        self.stream = None
        if not revalidate():
            raise ValueError("RESOURCE_NOT_FOUND")
        if time.monotonic() >= self.deadline:
            raise TimeoutError("Resource download timed out")
        destination = self.directory / name
        # link is atomic and fails if destination exists; unlike replace/rename
        # it never overwrites a pre-existing file or symlink.
        os.link(self.path, destination)
        return {"path": str(destination), "bytes": size, "sha256": digest}

    def __exit__(self, *unused):
        if self.stream is not None:
            self.stream.close()
        if self.path is not None:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
