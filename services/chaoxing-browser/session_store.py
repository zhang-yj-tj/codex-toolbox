"""Private, generation-bound recovery of session cookies in the SAME profile."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import tempfile


def protect(data, decrypt=False):
    if os.name != "nt":
        return data  # POSIX owner-only file/directory, like the browser profile.

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    def blob(value):
        buffer = ctypes.create_string_buffer(value)
        return buffer, Blob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))

    keep, source = blob(data)
    keep_entropy, entropy = blob(b"CodexToolbox/Chaoxing/shared-session/v1")
    output = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p,
                         ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not function(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(output)):
        raise ValueError("SESSION_STORAGE_UNAVAILABLE: use the original Windows user context; no plaintext fallback")
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        kernel.LocalFree(output.data)


class SessionStore:
    def __init__(self, data, generation):
        self.generation = generation
        self.directory = Path(data) / "sessions"
        self.path = self.directory / (generation + ".session")

    def save(self, session):
        self.directory.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            self.directory.chmod(0o700)
        body = json.dumps({"generation": self.generation, "session": session}).encode()
        prefix = b"CXS1W" if os.name == "nt" else b"CXS1P"
        sealed = prefix + protect(body)
        fd, temporary = tempfile.mkstemp(prefix=".session-", dir=self.directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(sealed)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if Path(temporary).exists():
                Path(temporary).unlink()

    def load(self):
        if not self.path.exists():
            return None
        try:
            data = self.path.read_bytes()
            prefix = b"CXS1W" if os.name == "nt" else b"CXS1P"
            if not data.startswith(prefix):
                raise ValueError()
            value = json.loads(protect(data[5:], decrypt=True))
            if value["generation"] != self.generation or not isinstance(value["session"], dict):
                raise ValueError()
            return value["session"]
        except (OSError, KeyError, ValueError):
            raise ValueError("SESSION_STORAGE_UNAVAILABLE: preserve the recovery file; use the original user context or explicitly request relogin") from None
